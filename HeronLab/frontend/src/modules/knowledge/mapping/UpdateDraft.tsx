import React from "react";
import type { DraftUpdate, RunCardView } from "../../../api";
import { MarkdownBody } from "../../../components/MarkdownReader";
import { useCardText } from "./cardText";

export type UpdateTab = "changes" | "whole" | "current";
type Draft = NonNullable<RunCardView["draft"]>;
export type UpdateDraftData = Draft & DraftUpdate;

export function asUpdate(draft: Draft | null): UpdateDraftData | null {
  return draft?.update ? (draft as UpdateDraftData) : null;
}

/** What the user should look at before an update is written, beside what every draft is checked for. */
export function updateNeedsAttention(d: UpdateDraftData): boolean {
  return d.outdated || d.kept.lost.length > 0 || d.differs.missing.length > 0 || d.changed_left.length > 0;
}

/** The material an update was written from, by book. */
export const UpdateSources: React.FC<{ draft: UpdateDraftData }> = ({ draft }) => {
  const mt = useCardText();
  return (
    <div className="muted">
      {draft.books
        .map(
          (b) =>
            mt("bookCount", { book: b.book, total: b.total }) +
            (b.new ? mt(b.same ? "bookNewSame" : "bookNew", { count: b.new, same: b.same }) : "")
        )
        .join(" + ")}
    </div>
  );
};

/** The text with an update in it. Unchanged paragraphs are left out unless ``whole``. */
export const UpdateText: React.FC<{ draft: UpdateDraftData; whole: boolean }> = ({ draft, whole }) => {
  const mt = useCardText();
  const rows: React.ReactNode[] = [];
  let skipped = 0;
  const flush = () => {
    if (skipped) {
      rows.push(
        <div key={`s${rows.length}`} className="muted map-seg-skip">
          {mt("unchangedBlocks", { count: skipped })}
        </div>
      );
    }
    skipped = 0;
  };
  draft.segments.forEach((segment, i) => {
    const { kind } = segment;
    if (kind === "same") {
      if (whole) rows.push(<MarkdownBody key={i} markdown={segment.markdown} />);
      else skipped += 1;
      return;
    }
    flush();
    rows.push(
      <div key={i} className={`map-seg is-${kind}`}>
        <span className="map-seg-label">{mt(`seg_${kind}`)}</span>
        <MarkdownBody markdown={kind === "removed" ? segment.before : segment.markdown} />
        {kind === "changed" && (
          <details>
            <summary className="muted">{mt("seg_before")}</summary>
            <MarkdownBody markdown={segment.before} />
          </details>
        )}
      </div>
    );
  });
  if (!rows.length) rows.push(<div key="none">{mt("noChanges")}</div>);
  else flush();
  return <>{rows}</>;
};

/** What the program found out about an update. */
export const UpdateChecks: React.FC<{ draft: UpdateDraftData }> = ({ draft }) => {
  const mt = useCardText();
  const { kept, added, differs } = draft;
  return (
    <div className="map-box">
      <strong>{mt("checks")}</strong>
      <div className="map-row map-checks">
        {kept.lost.length ? (
          <span className="badge failed">{mt("keptLost", { count: kept.lost.length, names: kept.lost.join("、") })}</span>
        ) : (
          kept.total > 0 && <span className="badge done">{mt("keptAll", { count: kept.total })}</span>
        )}
        {added.total > 0 && (
          <span className={`badge ${added.used === added.total ? "done" : "running"}`}>
            {mt(added.used === added.total ? "addedAll" : "addedSome", { count: added.total, used: added.used })}
          </span>
        )}
        {differs.shown > 0 && <span className="badge running">{mt("differsShown", { count: differs.shown })}</span>}
        {differs.missing.length > 0 && (
          <span className="badge failed">{mt("differsMissing", { count: differs.missing.length })}</span>
        )}
      </div>
      {draft.changed_left.length > 0 && (
        <div>
          {mt("changedLeft")}
          {draft.changed_left.map((i) => `${i.was} → ${i.text} (${i.short} ${i.page})`).join("；")}
        </div>
      )}
    </div>
  );
};
