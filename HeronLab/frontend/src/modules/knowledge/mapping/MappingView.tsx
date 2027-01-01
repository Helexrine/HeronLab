import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, type JobRecord, type LLMProfile } from "../../../api";
import { knowledgeApi, type MappingRun } from "../api";
import { ATTENTION_ID, MappingReview } from "../../../components/framework/mapping/MappingReview";
import { attentionSummary } from "../../../components/framework/mapping/AttentionView";
import { TargetSidebar } from "../../../components/framework/mapping/TargetSidebar";
import type { IsTabVisible } from "../../../components/framework/materials/useMaterialModules";
import type { ModulePlace } from "../../../components/framework/place";
import { InlineJobProgress, useJobs } from "../../../components/TaskProgressCenter";
import { useNoteModels } from "../../../components/textModels";
import type { AppSettings } from "../../../settings/appSettings";
import { cardTree, CardListStep } from "./CardListStep";
import { useCardText } from "./cardText";
import { cardApprovedCount, DraftStep, needsAttention, type DraftViewMode } from "./DraftStep";
import { MappingSettings } from "./MappingSettings";
import { asUpdate } from "./UpdateDraft";
import "../../../components/mapping.css";

interface Props {
  runId: string;
  /** Keeps the step and card of each pass. */
  place: ModulePlace;
  isTabVisible?: IsTabVisible;
  settings: AppSettings;
  onUpdateSettings: (patch: Partial<AppSettings>) => void;
  onClose: () => void;
}

const KINDS = ["kg_cards", "kg_chat", "kg_assign", "kg_draft"];
const text = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** One pass from material to card text, in four steps. */
export const MappingView: React.FC<Props> = ({ runId, place, isTabVisible, settings, onUpdateSettings, onClose }) => {
  const mt = useCardText();
  const [run, setRun] = useState<MappingRun | null>(null);
  const [step, setStepState] = useState(0);
  const [cid, setCidState] = useState(() => place.read("card", ATTENTION_ID, runId));
  const setStep = (next: number) => {
    setStepState(next);
    place.write("step", next, runId);
  };
  const setCid = (next: string) => {
    setCidState(next);
    place.write("card", next, runId);
  };
  const [error, setError] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const [reviewUnsureDuplicates, setReviewUnsureDuplicates] = useState(false);
  const [promptWriteAllAfterReview, setPromptWriteAllAfterReview] = useState(true);
  const [draftViewMode, setDraftViewMode] = useState<DraftViewMode>("reader");
  const [promptWriteAll, setPromptWriteAll] = useState(false);
  const [draftModelId, setDraftModelId] = useState("");
  const [profiles, setProfiles] = useState<LLMProfile[]>([]);
  const models = useNoteModels(profiles);
  const draftModel = models.find((m) => m.value === (draftModelId || profiles[0]?.id))?.label ?? mt("firstModel");

  const loadSettings = useCallback(() => {
    api.listLLMProfiles().then(setProfiles, () => undefined);
    knowledgeApi
      .getMappingSettings()
      .then((res) => {
        setReviewUnsureDuplicates(Boolean(res.settings.review_unsure_duplicates));
        setPromptWriteAllAfterReview(res.settings.prompt_write_all_after_review !== false);
        setDraftModelId(String(res.settings.draft_profile_id || ""));
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  // Answers can overtake each other: one asked for earlier never replaces a later one.
  const asked = useRef(0);
  const shown = useRef(0);
  const receive = useCallback(async <T extends MappingRun>(request: Promise<T>): Promise<T> => {
    const turn = ++asked.current;
    const next = await request;
    if (turn > shown.current) {
      shown.current = turn;
      setRun(next);
    }
    return next;
  }, []);

  const load = useCallback(async () => {
    try {
      await receive(knowledgeApi.getMappingRun(runId));
    } catch (e) {
      setError(text(e));
    }
  }, [runId, receive]);

  const onFinished = useCallback(
    (job: JobRecord) => {
      setError(job.status === "failed" ? job.error || job.message : "");
      void load();
    },
    [load]
  );
  const { jobs, reload } = useJobs(runId, { onFinished });
  // Drafts are saved one by one; each is shown as soon as it is there.
  const written = jobs.find((j) => j.kind === "kg_draft" && j.status === "running")?.progress_current;
  useEffect(() => {
    if (written) void load();
  }, [written, load]);
  const busy = jobs.some((j) => ["queued", "running", "cancelling"].includes(j.status));

  useEffect(() => {
    void load();
  }, [load]);
  // Opens where it was left, else at the step the pass has reached.
  useEffect(() => {
    if (!run || step) return;
    const left = place.read<number>("step", 0, runId);
    const there = left === 2 || (left === 3 && run.confirmed) || (left === 4 && run.assigned);
    setStepState(there ? left : run.update_of ? 4 : run.confirmed ? 3 : 2);
  }, [run, step, place, runId]);

  const act = async <T extends MappingRun>(action: () => Promise<T>): Promise<T | undefined> => {
    try {
      const next = await receive(action());
      setError("");
      return next;
    } catch (e) {
      setError(text(e));
    }
  };
  const onMarkRead = useCallback(
    (targetCid: string) => {
      void receive(knowledgeApi.markDraftRead(runId, targetCid)).catch(() => undefined);
    },
    [runId, receive]
  );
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

  if (!run)
    return (
      <div className="panel muted">
        {error || "…"}
        {error && (
          <button type="button" onClick={onClose}>
            {mt("backToMap")}
          </button>
        )}
      </div>
    );

  const cards = cardTree(run.cards.filter((c) => c.include && c.card_id)).map((t) => t.card);
  const activeCard = cards.some((c) => c.cid === cid) ? cid : cards[0]?.cid ?? "";
  const active = step === 3 && (cid === ATTENTION_ID || !cid) ? ATTENTION_ID : activeCard;
  const count = (id: string) => Object.values(run.assignments).filter((h) => h.cids.includes(id)).length;
  const summary = attentionSummary(
    run.items,
    run.assignments,
    run.duplicates,
    cards.map((c) => c.cid),
    reviewUnsureDuplicates
  );
  const meta = run.sections.map((s) => `${s.book} ${s.code || s.title}`).join(" · ");
  const labels = [mt("step1"), mt("step2"), mt("step3"), mt("step4")];
  const reachable = [false, !run.update_of, run.confirmed, run.assigned];
  const waiting = !run.confirmed ? !run.cards.length : !run.assigned;

  const sidebarTargets = [
    ...(step === 3 && run.assigned
      ? [
          {
            id: ATTENTION_ID,
            title: mt("needsYouAll"),
            count: summary.total,
            status: summary.total > 0 ? mt("watchN", { count: summary.total }) : "✓",
            statusKind: (summary.total > 0 ? "pending" : "done") as "pending" | "done",
            pinned: true,
          },
        ]
      : []),
    ...cards.map((c) => {
      if (step === 4) {
        const d = c.draft;
        const approvedCount = cardApprovedCount(run, c.cid);
        if (!d) {
          return {
            id: c.cid,
            title: c.title,
            count: approvedCount,
            status: approvedCount > 0 ? mt("notWrittenYet") : mt("noItemsBadge"),
            statusKind: "" as const,
            note: c.body.trim() ? mt("hasBodyBadge") : "",
          };
        }
        const update = asUpdate(d);
        const issues = [
          d.unsupported.length > 0 ? mt("unsupportedCount", { count: d.unsupported.length }) : "",
          d.unused.length > 0 ? mt("unusedCount", { count: d.unused.length }) : "",
          update
            ? update.added.total
              ? mt("updateNote", { count: update.added.total })
              : mt("updateNoteNone")
            : !d.written && c.body.trim()
              ? mt("hasBodyBadge")
              : "",
        ].filter(Boolean);
        if (d.written) {
          return {
            id: c.cid,
            title: c.title,
            count: approvedCount,
            status: mt(`written_${d.written}`),
            statusKind: "done" as const,
            note: issues.join(" · "),
          };
        }
        return {
          id: c.cid,
          title: c.title,
          count: approvedCount,
          status: !d.read ? mt("unreadBadge") : needsAttention(c) ? mt("needsCheck") : mt("readBadge"),
          statusKind: (!d.read || needsAttention(c) ? "pending" : "done") as "pending" | "done",
          note: issues.join(" · "),
        };
      }
      const cardNeeds = summary.byCard[c.cid] ?? 0;
      return {
        id: c.cid,
        title: c.title,
        count: count(c.cid),
        ...(step === 3 && run.assigned
          ? {
              status: cardNeeds > 0 ? mt("watchN", { count: cardNeeds }) : "✓",
              statusKind: (cardNeeds > 0 ? "pending" : "done") as "pending" | "done",
            }
          : {}),
        note: `${mt("nItems", { count: count(c.cid) })} · ${
          c.existing_id && !c.as_new ? mt("mergeInto", { title: c.existing_title }) : mt("isNew")
        }${c.draft?.written ? ` · ${mt(`written_${c.draft.written}`)}` : ""}`,
      };
    }),
  ];

  const showSidebar = step === 3 || (step === 4 && draftViewMode === "reader");

  return (
    <>
      {showSidebar && (
        <TargetSidebar
          title={mt("thisRun")}
          targets={sidebarTargets}
          activeId={step === 3 ? active : activeCard}
          onSelect={setCid}
          settings={settings}
          onUpdateSettings={onUpdateSettings}
        />
      )}
      <div className="kg-page map-page">
        <div className="panel">
          <div className="map-spread">
            <div>
              <h2>{run.update_of ? mt("updateRecord", { title: run.cards[0]?.title ?? "" }) : mt("fromBooks")}</h2>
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
                onClick={() => {
                  setStep(i + 1);
                  if (i + 1 !== 4) setPromptWriteAll(false);
                }}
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
                void start(() => (run.confirmed ? knowledgeApi.assignRunItems(run.id) : knowledgeApi.proposeRunCards(run.id)))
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
            onSave={(next) => void act(() => knowledgeApi.saveRunCards(run.id, next))}
            onChat={(message) => void start(() => knowledgeApi.sendRunChat(run.id, message))}
            onDecide={(index, apply) => void act(() => knowledgeApi.decideRunChat(run.id, index, apply))}
            onConfirm={() =>
              void start(async () => {
                await knowledgeApi.confirmRunCards(run.id);
                setStep(3);
              })
            }
          />
        )}
        {step === 3 && run.assigned && (
          <MappingReview
            reviewId={run.id}
            items={run.items}
            targets={cards.map((c) => ({ id: c.cid, title: c.title, parent: c.parent }))}
            targetId={active}
            targetWord={mt("cardWord")}
            changeTargetLabel={mt("changeCard")}
            homes={run.assignments}
            onHomes={async (change) => (await act(() => knowledgeApi.changeRunHomes(run.id, change)))?.skipped ?? 0}
            duplicates={run.duplicates}
            otherItems={run.others}
            onDuplicates={async (ids, action) => void (await act(() => knowledgeApi.changeRunDuplicates(run.id, ids, action)))}
            reviewUnsureDuplicates={reviewUnsureDuplicates}
            byRule={run.by_rule}
            onConfirmByRule={async () => void (await act(() => knowledgeApi.confirmRunByRule(run.id)))}
            onNewTarget={async (title, numbers) => void (await act(() => knowledgeApi.addRunCard(run.id, title, numbers)))}
            onTextChanged={load}
          >
            <div className="map-row" style={{ justifyContent: "flex-end" }}>
              <button
                type="button"
                className="primary"
                onClick={() => {
                  setStep(4);
                  setPromptWriteAll(promptWriteAllAfterReview);
                }}
              >
                {mt("next")}
              </button>
            </div>
          </MappingReview>
        )}
        {step === 4 && (
          <DraftStep
            run={run}
            cards={cards}
            cid={activeCard}
            viewMode={draftViewMode}
            promptWriteAll={promptWriteAll}
            busy={busy}
            model={draftModel}
            act={act}
            onSelect={setCid}
            onViewModeChange={setDraftViewMode}
            onDismissPrompt={() => setPromptWriteAll(false)}
            onWrite={(targetCid, feedback) => void start(() => knowledgeApi.writeRunDraft(run.id, targetCid, feedback))}
            onWriteBatch={(body) => void start(() => knowledgeApi.writeRunDraftsBatch(run.id, body))}
            onMarkRead={onMarkRead}
          />
        )}
      </div>
      {showSettings && (
        <MappingSettings
          isTabVisible={isTabVisible}
          onClose={() => {
            setShowSettings(false);
            loadSettings();
          }}
        />
      )}
    </>
  );
};
